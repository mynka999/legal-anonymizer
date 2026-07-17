# -*- coding: utf-8 -*-
"""Точка входа для exe."""
import sys


def main():
    if "--selftest" in sys.argv:
        # смоук-тест собранного exe: открыть окно, закрыть, записать маркер
        import os
        import tempfile
        from anon.gui import App
        app = App()
        app.after(4000, app.destroy)
        app.mainloop()
        marker = os.path.join(tempfile.gettempdir(), "anon_selftest_ok.txt")
        with open(marker, "w") as f:
            f.write("ok")
        return
    from anon.gui import run
    run()


if __name__ == "__main__":
    main()
