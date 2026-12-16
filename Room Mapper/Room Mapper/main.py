import sys

from PySide6.QtWidgets import QApplication

from room_mapper.app_window import AppWindow
from room_mapper.look import apply_look


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Room Mapper")
    apply_look(app)
    window = AppWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
