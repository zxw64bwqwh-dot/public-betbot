import ast
from pathlib import Path

p = Path(r"C:\betbot\betbot\ingest\odds.py")

# utf-8-sig strips BOM if present
src = p.read_text(encoding="utf-8-sig")

tree = ast.parse(src)

funcs = []
classes = []
imports = []

for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef):
        funcs.append(node.name)
    if isinstance(node, ast.ClassDef):
        classes.append(node.name)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        imports.append(ast.get_source_segment(src, node))

print(f"File: {p}")
print("\nTop-level functions:")
for f in sorted(set(funcs)):
    print(" -", f)

print("\nTop-level classes:")
for c in sorted(set(classes)):
    print(" -", c)

print("\nImports (first 60):")
for line in imports[:60]:
    print(line)
