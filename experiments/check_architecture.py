"""Fail if Web or DPC HTTP views bypass the service layer for persistence."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "websocket"}


def is_route(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr in HTTP_METHODS
        and isinstance(decorator.func.value, ast.Name)
        and (decorator.func.value.id.endswith("router") or decorator.func.value.id == "app")
        for decorator in node.decorator_list
    )


def persistence_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (
        node.func.attr in {"execute", "executemany", "connection"}
    )


def main() -> None:
    routes = 0
    violations = []
    for folder in (ROOT / "web/server/app", ROOT / "dpc/api/app"):
        for path in folder.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and is_route(node):
                    routes += 1
                    if any(persistence_call(child) for child in ast.walk(node)):
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name}")
    if violations:
        raise SystemExit("Direct persistence access in HTTP routes:\n" + "\n".join(violations))
    print(f"PASS {routes} HTTP/WebSocket routes avoid direct persistence calls")


if __name__ == "__main__":
    main()
