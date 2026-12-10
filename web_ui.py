from pathlib import Path

HERE = Path(__file__).resolve().parent / "ui"


def parts():
    return (HERE / "page.html").read_text(), (HERE / "app.css").read_text(), (HERE / "app.js").read_text()


PAGE, CSS, JS = parts()


def render(nonce, base, csrf):
    page = PAGE.replace("__CSS__", CSS).replace("__JS__", JS)
    return page.replace("__NONCE__", nonce).replace("__BASE__", base).replace("__CSRF__", csrf)
