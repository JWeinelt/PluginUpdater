
import sys
import threading
import time
from math import floor
import re

BLACK = "\033[30m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"
WHITE = "\033[37m"

BOLD = "\033[1m"
UNDERLINE = "\033[4m"
RESET = "\033[0m"

FORMATS = {
    "black": BLACK,
    "red": RED,
    "green": GREEN,
    "yellow": YELLOW,
    "blue": BLUE,
    "magenta": MAGENTA,
    "cyan": CYAN,
    "white": WHITE,
    "bold": BOLD,
    "underline": UNDERLINE
}


def print_formatted(text: str) -> str:
    pattern = re.compile(r"<(/?)(\w+)>")
    stack = []

    def replace(match):
        closing, tag = match.groups()
        tag = tag.lower()

        if tag not in FORMATS:
            return match.group(0)

        if closing:
            if tag in stack:
                stack.remove(tag)

            return RESET + "".join(FORMATS[item] for item in stack)

        stack.append(tag)
        return FORMATS[tag]

    formatted = pattern.sub(replace, text)
    return formatted + RESET

class Progressbar:
    SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, console, text, max_val=100, size=40):
        self.console = console
        self.text = text
        self.max_val = max_val
        self.size = size
        self.current = 0
        self.finished = False
        self.frame = 0

    def update(self, value):
        with self.console.lock:
            self.current = min(value, self.max_val)
            self.finished = self.current >= self.max_val

    def increment(self, value=1):
        self.update(self.current + value)

    def render(self):
        percent = min(self.current / self.max_val, 1)
        filled = floor(percent * self.size)
        bar = "█" * filled + "-" * (self.size - filled)

        if self.finished:
            spinner = "<green>OK</green>"
        else:
            spinner = f"<blue>{self.SPINNER_FRAMES[self.frame % len(self.SPINNER_FRAMES)]}</blue>"

        return (
            f"<white>{self.text}</white>\n"
            f"{spinner} <yellow>[{bar}]</yellow> "
            f"<blue>{percent * 100:.1f} %</blue>"
        )


class Console:
    def __init__(self, interval=0.1):
        self.progressbars = []
        self.logs = []
        self.interval = interval
        self.lock = threading.RLock()
        self.running = threading.Event()
        self.thread = None
        self.rendered_lines = 0

    def add_progressbar(self, text, max_val=100, size=40):
        progressbar = Progressbar(self, text, max_val, size)

        with self.lock:
            self.progressbars.append(progressbar)
            self._render()

        return progressbar

    def log(self, message):
        with self.lock:
            self.logs.append(message)
            self._render()

    def start(self):
        if self.running.is_set():
            return

        self.running.set()
        self.thread = threading.Thread(target=self._update, daemon=True)
        self.thread.start()

    def stop(self):
        self.running.clear()

        if self.thread:
            self.thread.join()

        with self.lock:
            self._render()
            sys.stdout.write("\n")
            sys.stdout.flush()

    def _update(self):
        while self.running.is_set():
            with self.lock:
                for progressbar in self.progressbars:
                    if not progressbar.finished:
                        progressbar.frame += 1

                self._render()

            time.sleep(self.interval)

    def _render(self):
        if self.rendered_lines:
            sys.stdout.write(print_formatted(f"\033[{self.rendered_lines}A"))

        lines = []

        for log in self.logs:
            lines.append(log)

        for progressbar in self.progressbars:
            lines.extend(progressbar.render().split("\n"))

        for line in lines:
            sys.stdout.write(print_formatted("\033[2K" + line + "\n"))

        for _ in range(max(0, self.rendered_lines - len(lines))):
            sys.stdout.write(print_formatted("\033[2K\n"))

        self.rendered_lines = len(lines)
        sys.stdout.flush()

def main():
    console = Console()
    console.start()

    console.log("<green>Installer gestartet</green>")

    java = console.add_progressbar("Download Java Runtime", 100)
    libraries = console.add_progressbar("Download Libraries", 100)
    plugins = console.add_progressbar("Installiere Plugins", 10)
    caesar: Progressbar

    for i in range(100):
        java.update(i + 1)
        libraries.update(min(i + 1, 65))

        if i < 10:
            plugins.update(i + 1)

        if i % 20 == 0:
            console.log(f"<cyan>Download-Status: {i}%</cyan>")

        if i == 30:
            caesar = console.add_progressbar("Caesar", 100)

        if i > 30:
            caesar.update(i + 1)

        time.sleep(0.1)

    console.log("<green>Installation abgeschlossen!</green>")
    console.stop()
    time.sleep(3)

if __name__ == "__main__":
    main()