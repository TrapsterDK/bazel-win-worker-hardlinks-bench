"""Generates a Java workspace: LAYERS layers of WIDTH java_library targets, each with CLASSES
classes, every library depending on three libraries of the layer below, and a java_binary on top.

Usage: python gen_workspace.py <dir> [layers] [width] [classes]
"""

import os
import sys

out = sys.argv[1]
LAYERS = int(sys.argv[2]) if len(sys.argv) > 2 else 8
WIDTH = int(sys.argv[3]) if len(sys.argv) > 3 else 10
CLASSES = int(sys.argv[4]) if len(sys.argv) > 4 else 8


def write(path, text):
    path = os.path.join(out, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


write(
    "MODULE.bazel",
    'module(name = "bench")\n\nbazel_dep(name = "rules_java", version = "10.0.0")\n',
)
write(
    ".bazelrc",
    "common --java_language_version=21 --java_runtime_version=remotejdk_21\n"
    "common --tool_java_language_version=21 --tool_java_runtime_version=remotejdk_21\n",
)


def deps_of(layer, i):
    if layer == 0:
        return []
    return sorted({(layer - 1, (i + k) % WIDTH) for k in (0, 3, 7)})


for layer in range(LAYERS):
    for i in range(WIDTH):
        pkg = "l%d/lib%d" % (layer, i)
        jpkg = "bench.l%d.lib%d" % (layer, i)
        deps = deps_of(layer, i)
        for c in range(CLASSES):
            calls = "\n".join(
                "        acc += bench.l%d.lib%d.C%d.f(acc + %d, names);" % (dl, di, c % CLASSES, n)
                for n, (dl, di) in enumerate(deps)
            )
            write(
                "%s/src/C%d.java" % (pkg, c),
                f"""package {jpkg};

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Function;
import java.util.stream.Collectors;

/** Generated class {c} of {jpkg}. */
public final class C{c} {{
  private C{c}() {{}}

  public record Item(String name, int weight) {{}}

  public static <T extends Comparable<T>> T max(List<T> xs) {{
    T best = xs.get(0);
    for (T x : xs) {{
      if (x.compareTo(best) > 0) {{
        best = x;
      }}
    }}
    return best;
  }}

  public static Map<String, Integer> index(List<Item> items, Function<Item, String> key) {{
    return items.stream()
        .collect(Collectors.toMap(key, Item::weight, Integer::sum, TreeMap::new));
  }}

  public static int f(int seed, List<String> names) {{
    List<Item> items = names.stream().map(n -> new Item(n, n.length())).toList();
    int acc = seed * {c + 1} + {layer * 100 + i};
{calls}
    List<Integer> ws = new ArrayList<>();
    for (Item it : items) {{
      ws.add(it.weight() ^ acc);
    }}
    return ws.isEmpty() ? acc : acc + max(ws) + index(items, Item::name).size();
  }}
}}
""",
            )
        dep_labels = "".join('        "//l%d/lib%d",\n' % d for d in deps)
        write(
            "%s/BUILD.bazel" % pkg,
            f"""load("@rules_java//java:java_library.bzl", "java_library")

java_library(
    name = "lib{i}",
    srcs = glob(["src/*.java"]),
    visibility = ["//visibility:public"],
    deps = [
{dep_labels}    ],
)
""",
        )

top = LAYERS - 1
write(
    "app/src/Main.java",
    "package bench.app;\n\npublic final class Main {\n  public static void main(String[] args) {\n    int acc = 0;\n"
    + "".join(
        "    acc += bench.l%d.lib%d.C0.f(acc, java.util.List.of(\"a\", \"bb\"));\n" % (top, i)
        for i in range(WIDTH)
    )
    + '    System.out.println(acc);\n  }\n}\n',
)
write(
    "app/BUILD.bazel",
    'load("@rules_java//java:java_binary.bzl", "java_binary")\n\n'
    'java_binary(\n    name = "app",\n    srcs = ["src/Main.java"],\n'
    '    main_class = "bench.app.Main",\n    deps = [\n'
    + "".join('        "//l%d/lib%d",\n' % (top, i) for i in range(WIDTH))
    + "    ],\n)\n",
)
print("generated %d libraries with %d classes each" % (LAYERS * WIDTH, CLASSES))
