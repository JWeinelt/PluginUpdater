import argparse
import re
import os
import sys
import threading
import time
from dataclasses import dataclass
import xml.etree.ElementTree as Et
from math import floor

import requests
import yaml
import zipfile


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


@dataclass(frozen=True)
class Plugin:
    name: str
    version: str
    file_path: str


class RawPlugin:
    def __init__(self, plugin_id: str, name: str):
        self.plugin_id = plugin_id
        self.name = name
        self.latest_version = None
        self.download_url = None
        self.download_size = 0

class PluginManager:
    discovered_plugins = {}
    raw_plugins = []

    def __init__(self, working_dir: str):
        os.chdir(working_dir)
        self.working_dir = working_dir
        self.downloads_folder = os.path.join(working_dir, "downloads")

        print(f"Using working directory: {working_dir}")
        self.generate_base_folders()

    def start(self):
        print("Discovering plugin JARs...")
        self.discover_plugins()
        print(f"Found {len(self.discovered_plugins)} plugins.")

    @staticmethod
    def modrinth_headers() -> dict[str, str]:
        return {
            "User-Agent": "JWeinelt/PluginManager/v1.0.0"
        }

    def discover_plugins(self, directory: str | None = None):
        for root, dirs, files in os.walk(directory or self.working_dir):
            for file in files:
                if file.endswith(".jar"):
                    plugin = self.get_plugin_data(os.path.join(root, file))
                    if plugin is None: continue
                    jars = self.discovered_plugins.get(plugin.name, [])
                    jars.append(plugin)
                    self.discovered_plugins[plugin.name] = jars
            for d in dirs:
                self.discover_plugins(d)



    def get_plugin_data(self, file) -> Plugin | None:
        with zipfile.ZipFile(file, "r") as jar:
            if "plugin.yml" not in jar.namelist():
                return None
            content = jar.read("plugin.yml").decode("utf-8")
            yml = yaml.safe_load(content)

            plugin = Plugin(
                name=yml["name"],
                version=yml["version"],
                file_path=file
            )
            return plugin


    def get_raw_plugin_data(self):
        tree = Et.parse("plugins.xml")
        root = tree.getroot()
        plugins = root.find("plugins")
        if plugins is None: return
        for plugin in plugins.findall("plugin"):
            attribs = plugin.attrib
            plugin_id = attribs.get("id")
            name = plugin.text
            if plugin_id is None: continue
            if name is None: continue
            self.raw_plugins.append(RawPlugin(plugin_id=plugin_id, name=name))


    def record_plugin_version(self, plugin_id: str, version_id: str, version_name: str, file_url: str):
        file = os.path.join(self.downloads_folder, plugin_id, "versions.xml")
        if os.path.exists(file):
            tree = Et.parse(file)
            root = tree.getroot()
        else:
            root = Et.Element("versions")
            tree = Et.ElementTree(root)

        version = root.find(version_id)

        if version is None:
            version = Et.SubElement(root, version_id)

        version.text = version_name
        version.attrib["url"] = file_url

        Et.indent(tree, space="    ")
        tree.write(
            file,
            encoding="utf-8",
            xml_declaration=True,
        )

    def get_latest_version_file(self, plugin_id: str):
        url = f'https://api.modrinth.com/v2/project{plugin_id}/version'
        params = {
            "loaders": ["paper"],
            "include_changelog": False
        }
        response = requests.get(url, headers=self.modrinth_headers(), params=params)
        if response.status_code == 200:
            data = response.json()
            version_id = data.get("id")
            version_number = data.get("version_number")
            latest_file = data.get("files")[0]
            latest_file_url = latest_file.get("url")
            self.record_plugin_version(plugin_id, version_id, version_number, latest_file_url)



    def download_version(self, plugin_id: str, version_id: str, file_url: str):
        destination_file = os.path.join(self.downloads_folder, plugin_id, f"{version_id}.jar")
        if os.path.exists(destination_file):
            print(f"File {version_id} for plugin {plugin_id} already exists.")
            return




    def generate_base_folders(self):
        os.makedirs(self.downloads_folder, exist_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-d", "--dir", help="Working directory path", default=".")
    args = parser.parse_args()

    working_dir = os.path.abspath(args.dir)
    manager = PluginManager(working_dir)
    manager.start()



if __name__ == '__main__':
    main()