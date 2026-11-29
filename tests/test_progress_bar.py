import os
import threading
from datetime import time
from math import floor
from time import sleep
import re

import sys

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


def print_formatted(text: str):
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
    print(formatted + RESET)

class Progressbar:
    SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def __init__(self, text: str, max_val: int = 100, size: int = 50):
        self.text = text
        self.max_val = max_val
        self.size = size
        self.current = 0

        self.running = threading.Event()
        self.thread = None


    def _periodic_update(self):
        index = 0

        while self.running.is_set():
            frame = self.SPINNER_FRAMES[index % len(self.SPINNER_FRAMES)]

            self._clear_screen()
            self.display_progress(frame)

            index += 1
            sleep(0.1)

    def initialize(self):
        self._clear_screen()
        self.display_progress(0)
        self.running.set()
        self.thread = threading.Thread(target=self._periodic_update, daemon=True)
        self.thread.start()

    def display_progress(self, spinner: str):
        progress_char = "█"

        bars_to_display = int(floor((self.current / self.max_val) * self.size))
        percent = round((self.current / self.max_val) * 100, 1)
        rest = self.size - bars_to_display

        display = "[" + (progress_char * bars_to_display) + "-" * rest + "]"

        if self.current >= self.max_val:
            spinner = "<green>OK</green>"

        text_size = len(self.text)
        text_begin = int(floor((self.size - text_size) / 2))
        print_formatted("<white>" + " " * text_begin + self.text + "</white>")
        print_formatted(f"<blue>{spinner}</blue> <yellow>" + display + f" </yellow><blue>{percent} % - ETA: 01:20</blue>")

    def update_progress(self, new_val: int):
        self.current = new_val

        if new_val > self.max_val:
            self.running.clear()

            if self.thread:
                self.thread.join()


    @staticmethod
    def _clear_screen():
        #os.system('cls' if os.name == 'nt' else 'clear')
        sys.stdout.write("\033[2K")
        sys.stdout.flush()

def main():
    progress = Progressbar("Some progress to display", 100, 50)
    progress.initialize()

    sleep(1)
    progress.update_progress(2)
    sleep(1)
    progress.update_progress(10)
    for i in range(102):
        progress.update_progress(i)
        sleep(0.1)

if __name__ == "__main__":
    main()