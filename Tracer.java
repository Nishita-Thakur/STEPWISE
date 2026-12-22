import com.sun.jdi.*;
import com.sun.jdi.event.*;
import com.sun.jdi.request.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;

public class Tracer {
    static Map<String,String> heap = new LinkedHashMap<>();
    static ThreadReference thread;
    static StringBuffer out = new StringBuffer();

    static String q(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray())
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c < 32) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        return b.append('"').toString();
    }
    static Value call(ObjectReference o, String name) throws Exception {
        Method m = ((ClassType) o.referenceType()).concreteMethodByName(name, name.equals("toString") ? "()Ljava/lang/String;" : "()[Ljava/lang/Object;");
        return o.invokeMethod(thread, m, List.of(), ObjectReference.INVOKE_SINGLE_THREADED);
    }
    static String list(String kind, List<Value> vs, int d) throws Exception {
        List<String> r = new ArrayList<>();
        for (Value v : vs.subList(0, Math.min(vs.size(), 100))) r.add(show(v, d + 1));
        return "{\"k\":" + q(kind) + ",\"v\":[" + String.join(",", r) + "]}";
    }
    static String show(Value v, int d) throws Exception {
        if (v == null) return "{\"k\":\"ptr\",\"to\":null}";
        if (d > 4) return q("...");
        if (v instanceof StringReference s) return q(s.value());
        if (v instanceof ArrayReference a) return list("array", a.getValues(), d);
        if (!(v instanceof ObjectReference o)) return q(v.toString());
        String type = o.referenceType().name();
        if (type.startsWith("java.")) {
            Field boxed = o.referenceType().fieldByName("value");
            if (type.startsWith("java.lang.") && boxed != null) return q(o.getValue(boxed).toString());
            String simple = type.substring(type.lastIndexOf('.') + 1);
            if (simple.endsWith("Map")) return q(((StringReference) call(o, "toString")).value());
            if (((ClassType) o.referenceType()).concreteMethodByName("toArray", "()[Ljava/lang/Object;") == null) return q(simple);
            String kind = simple.contains("Stack") ? "stack" : simple.contains("Deque") ? "queue" : simple.contains("Set") ? "set" : "vector";
            return list(kind, ((ArrayReference) call(o, "toArray")).getValues(), d);
        }
        String id = "o" + o.uniqueID();
        if (!heap.containsKey(id) && heap.size() < 60) {
            heap.put(id, "{}");
            List<String> f = new ArrayList<>();
            for (Field x : o.referenceType().allFields())
                if (!x.isStatic()) f.add(q(x.name()) + ":" + show(o.getValue(x), d + 1));
            heap.put(id, "{" + String.join(",", f) + "}");
        }
        return "{\"k\":\"ptr\",\"to\":" + q(id) + "}";
    }
    static void pump(InputStream in) {
        Thread t = new Thread(() -> {
            try { Reader r = new InputStreamReader(in); int c; while ((c = r.read()) >= 0 && out.length() < 5000) out.append((char) c); }
            catch (IOException e) {}
        });
        t.setDaemon(true); t.start();
    }
    public static void main(String[] args) throws Exception {
        var con = Bootstrap.virtualMachineManager().defaultConnector();
        var a = con.defaultArguments();
        a.get("main").setValue(args[0]);
        a.get("options").setValue("-cp .");
        VirtualMachine vm = con.launch(a);
        Process p = vm.process();
        pump(p.getInputStream()); pump(p.getErrorStream());
        p.getOutputStream().write(Files.readAllBytes(Path.of("input.txt"))); p.getOutputStream().close();
        var erm = vm.eventRequestManager();
        var prep = erm.createClassPrepareRequest(); prep.addClassFilter(args[0]); prep.enable();
        List<String> steps = new ArrayList<>();
        try {
            while (steps.size() < 500) {
                EventSet set = vm.eventQueue().remove();
                for (Event e : set) {
                    if (e instanceof ClassPrepareEvent c) {
                        for (Method m : c.referenceType().methodsByName("main")) erm.createBreakpointRequest(m.location()).enable();
                    } else if (e instanceof LocatableEvent le) {
                        thread = le.thread();
                        if (e instanceof BreakpointEvent) {
                            var s = erm.createStepRequest(thread, StepRequest.STEP_LINE, StepRequest.STEP_INTO);
                            for (String x : new String[]{"java.*", "jdk.*", "sun.*"}) s.addClassExclusionFilter(x);
                            s.enable();
                        }
                        heap.clear();
                        List<String> stack = new ArrayList<>();
                        for (int i = 0; i < thread.frameCount(); i++) {
                            StackFrame f = thread.frame(i);
                            var vals = f.getValues(f.visibleVariables());
                            List<String> vars = new ArrayList<>();
                            String func = f.location().method().name();
                            // read everything from the frame first: show() may invoke methods, which invalidates it
                            var self = f.thisObject();
                            var type = f.location().declaringType();
                            // re-fetch values: invoking methods invalidates the frame
                            for (var en : vals.entrySet()) vars.add(q(en.getKey().name()) + ":" + show(en.getValue(), 0));
                            if (self != null) vars.add("\"this\":" + show(self, 0));
                            if (i == 0) for (Field x : type.fields())
                                if (x.isStatic() && !x.isSynthetic()) vars.add(q(x.name()) + ":" + show(type.getValue(x), 0));
                            stack.add("{\"func\":" + q(func) + ",\"vars\":{" + String.join(",", vars) + "}}");
                        }
                        List<String> h = new ArrayList<>();
                        heap.forEach((k, v) -> h.add(q(k) + ":" + v));
                        Thread.sleep(2);
                        steps.add("{\"line\":" + le.location().lineNumber() + ",\"stack\":[" + String.join(",", stack)
                            + "],\"heap\":{" + String.join(",", h) + "},\"out\":" + q(out.toString()) + "}");
                    }
                }
                set.resume();
            }
            vm.exit(0);
        } catch (VMDisconnectedException done) {}
        Thread.sleep(100);
        Files.writeString(Path.of("trace.json"), "{\"steps\":[" + String.join(",", steps) + "],\"output\":" + q(out.toString()) + ",\"error\":null}");
    }
}
