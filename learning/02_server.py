import os

from agents.tools import build_server


class FakeSession:
    def list_dates(self):
        return f"2023-05-30 | 100% clear | {str(os.getpid())}"

    def view(self, days, cells, style, outlines):
        print("view was called with", days, cells, style, outlines)
        return "A fake picture", b"not really a jpeg"


server = build_server(FakeSession())


if __name__ == "__main__":
    server.run(transport="http", port=8123)
