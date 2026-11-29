import argparse
import json
import re
import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass
import xml.etree.ElementTree as Et
from datetime import datetime, timezone, timedelta
from math import floor
from pathlib import Path

import requests
from urllib.request import Request, urlopen
import yaml
import zipfile

from filelock import FileLock, Timeout

__version__ = "1.0.0"
__author__ = "Julian Weinelt"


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


    def download_file(self, url: str, destination: str, chunk_size: int = 1024 * 64):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)

        temporary_file = destination.with_suffix(destination.suffix + ".part")

        try:
            request = Request(
                url,
                headers={
                    "User-Agent": "JWeinelt/PluginManager/v1.0.0"
                }
            )

            with urlopen(request, timeout=30) as response:
                total_size = int(response.headers.get("Content-Length", 0))

                progress = self.add_progressbar(
                    destination.name,
                    max_val=total_size if total_size > 0 else 1
                )

                downloaded = 0

                with open(temporary_file, "wb") as file:
                    while True:
                        chunk = response.read(chunk_size)

                        if not chunk:
                            break

                        file.write(chunk)
                        downloaded += len(chunk)

                        if total_size > 0:
                            progress.update(downloaded)

                if total_size == 0:
                    progress.update(1)

                os.replace(temporary_file, destination)

                self.log(f"<green>Download finished: {destination.name}</green>")

                return destination

        except Exception:
            if temporary_file.exists():
                temporary_file.unlink()

            raise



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
        self.latest_version_id = None
        self.download_url = None
        self.download_size = 0

class PluginManager:
    discovered_plugins: dict[str, list[Plugin]] = {}
    raw_plugins: list[RawPlugin] = []

    def __init__(self, working_dir: str, discover_dir: str, skip_cache: bool = False):
        self._skip_cache = skip_cache

        self.console = Console()

        os.chdir(working_dir)
        self.discover_dir = discover_dir
        self.working_dir = working_dir
        self.downloads_folder = os.path.join(working_dir, "downloads")
        self.custom_folder = os.path.join(working_dir, "custom")
        self.cache_folder = os.path.join(working_dir, ".cache")

        self.console.log(f"Using working directory: {working_dir}")
        self.generate_base_folders()


    def start(self):
        self.console.log("Discovering plugin JARs...")
        self.discover_plugins()
        self.console.log(f"Found <green>{len(self.discovered_plugins)}</green> plugins.")
        self.console.log(f"Indexing local plugin registry...")
        self.get_raw_plugin_data()
        self.console.log(f"Found <blue>{len(self.raw_plugins)}</blue> indices.")

        self.console.log(f"Downloading latest version information...")
        self.update_version_indices()

        self.console.log(f"Starting download of plugin files...")
        for plugin in self.raw_plugins:
            self.load_plugin_versions(plugin.plugin_id)

        result = self.update_plugins()
        copied = result[0]
        skipped = result[1]
        errored = result[2]
        self.console.log(f"<blue>Plugins updated:</blue> <green>{copied}</green>")
        self.console.log(f"<blue>Plugins skipped:</blue> <yellow>{skipped}</yellow>")
        self.console.log(f"<blue>Errors:</blue> <red>{errored}</red>")

        self.console.log("Goodbye!")


    def update_version_indices(self):
        index_path = self._relative("meta.index")
        use_cache = False
        if os.path.exists(index_path):
            with open(index_path, 'r') as f:
                last_wrote = int(f.read())
                wrote_time = datetime.fromtimestamp(last_wrote, tz=timezone.utc)
                now = datetime.now(timezone.utc)
                if not now - wrote_time > timedelta(days=1) and not self._skip_cache:
                    self.console.log("<yellow>Using version cache. Use --skip-cache to disable.</yellow>")
                    use_cache = True


        update_bar = self.console.add_progressbar("Downloading meta...", len(self.raw_plugins))
        for raw in self.raw_plugins:
            plugin_id = raw.plugin_id
            self.get_latest_version_file(plugin_id, raw, use_cache=use_cache)
            update_bar.increment(1)


        with open(index_path, 'w') as f:
            now = datetime.now(timezone.utc)
            f.write(str(int(now.timestamp())))

    def _relative(self, *names):
        return os.path.join(self.working_dir, *names)

    @staticmethod
    def modrinth_headers() -> dict[str, str]:
        return {
            "User-Agent": "JWeinelt/PluginManager/v1.0.0"
        }

    def discover_plugins(self, directory: str | None = None):
        for root, dirs, files in os.walk(directory or self.discover_dir):
            for file in files:
                if file.endswith(".jar") and root.endswith("plugins"):
                    plugin = self.get_plugin_data(os.path.join(root, file))
                    if plugin is None: continue
                    jars = self.discovered_plugins.get(plugin.name, [])
                    jars.append(plugin)
                    self.discovered_plugins[plugin.name] = jars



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
        tree = Et.parse(os.path.join(self.working_dir, "plugins.xml"))
        root = tree.getroot()
        for plugin in root.findall("plugin"):
            attribs = plugin.attrib
            name = attribs.get("name")
            plugin_id = plugin.text
            if plugin_id is None: continue
            if name is None: continue
            self.raw_plugins.append(RawPlugin(plugin_id=plugin_id, name=name))


    def record_plugin_version(self, plugin_id: str, version_id: str, version_name: str, file_url: str):
        self.console.log(f"Creating record for {plugin_id}")
        file = os.path.join(self.downloads_folder, plugin_id, "versions.xml")
        os.makedirs(os.path.join(self.downloads_folder, plugin_id), exist_ok=True)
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

    def get_latest_version_file(self, plugin_id: str, raw_plugin: RawPlugin, use_cache: bool = False):
        data = None
        cache_file = os.path.join(self.cache_folder, plugin_id + ".json")
        if use_cache:
            with open(cache_file, "r") as f:
                data = json.load(f)
        else:
            url = f'https://api.modrinth.com/v2/project/{plugin_id}/version?loaders=["paper"]&include_changelog=false'

            response = requests.get(url, headers=self.modrinth_headers())
            if response.status_code == 200:
                data = response.json()[0]
                with open(cache_file, "w") as f:
                    json.dump(data, f)
            else:
                self.console.log(f"<red>Failed to get information. Code: {response.status_code}</red>")

        if data is None: return

        version_id = data.get("id")
        version_number = data.get("version_number")
        latest_file = data.get("files")[0]
        latest_file_url = latest_file.get("url")
        raw_plugin.download_url = latest_file_url
        raw_plugin.latest_version = version_number
        raw_plugin.latest_version_id = version_id
        self.record_plugin_version(plugin_id, version_id, version_number, latest_file_url)



    def download_version(self, plugin_id: str, version_id: str, file_url: str):
        self.console.log(f"Starting download of {version_id}@{plugin_id}")
        destination_file = os.path.join(self.downloads_folder, plugin_id, f"{version_id}.jar")
        if os.path.exists(destination_file):
            print(f"File {version_id} for plugin {plugin_id} already exists.")
            return

        self.console.download_file(file_url, destination_file)



    def load_plugin_versions(self, plugin_id: str):
        file = os.path.join(self.downloads_folder, plugin_id, "versions.xml")
        if not os.path.exists(file): return
        tree = Et.parse(file)
        rt = tree.getroot()

        version = rt[0]

        version_id = version.tag
        url = version.attrib.get("url", None)
        if url is None:
            self.console.log(f"<yellow>Version {version_id} for plugin {plugin_id} not found.</yellow>")
            return
        name = version.text
        self.console.log(f"Loading version {version_id} for plugin {plugin_id}: {name}")
        self.download_version(plugin_id, version_id, url)

    def generate_base_folders(self):
        os.makedirs(self.downloads_folder, exist_ok=True)
        os.makedirs(self.custom_folder, exist_ok=True)
        os.makedirs(self.cache_folder, exist_ok=True)

    def get_raw_plugin_by_name(self, plugin_name: str) -> RawPlugin | None:
        for raw in self.raw_plugins:
            if raw.name == plugin_name: return raw
        return None

    def update_plugins(self):
        self.console.log("<green>Starting plugin update process...</green>")
        copied = 0
        skipped = 0
        error = 0
        progress = self.console.add_progressbar("Updating plugins...", len(self.discovered_plugins))
        for plugin_name in self.discovered_plugins:
            for plugin in self.discovered_plugins[plugin_name]:
                raw_plugin = self.get_raw_plugin_by_name(plugin.name)
                if raw_plugin is None:
                    self.console.log(f"<yellow>No raw data has been found for {plugin.name}</yellow>")
                    break
                updated_file = os.path.join(self.downloads_folder, raw_plugin.plugin_id, raw_plugin.latest_version_id + ".jar")
                try:
                    if plugin.version == raw_plugin.latest_version:
                        skipped += 1
                    else:
                        shutil.copy(updated_file, plugin.file_path)
                        copied += 1
                        self.console.log(f"Copied {updated_file} to {plugin.file_path}")
                        self.console.log(f"Old version: {plugin.version}//New: {raw_plugin.latest_version}")
                except Exception:
                    error += 1
                finally:
                    progress.increment(1)

        return copied, skipped, error


def _print_license():
    print("""
        PluginManager - A utility to update all your Minecraft servers.
        Copyright (C) 2026  Julian Weinelt
    
        This program is free software: you can redistribute it and/or modify
        it under the terms of the GNU General Public License as published by
        the Free Software Foundation, either version 3 of the License, or
        any later version.
    
        This program is distributed in the hope that it will be useful,
        but WITHOUT ANY WARRANTY; without even the implied warranty of
        MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
        GNU General Public License for more details.
    """)

def main():
    _print_license()
    parser = argparse.ArgumentParser()
    parser.add_argument("-d", "--dir", help="Working directory path", default=".")
    parser.add_argument("-pl", "--plugins", help="Working directory path", default=".")
    parser.add_argument("--skip-cache", action="store_true", help="Skip local file cache", default=False)
    args = parser.parse_args()

    working_dir = os.path.abspath(args.dir)
    discover_dir = os.path.abspath(args.plugins)
    manager = PluginManager(working_dir, discover_dir, args.skip_cache)
    manager.start()



if __name__ == '__main__':
    lock = FileLock("app.lock")
    try:
        with lock.acquire(timeout=0):
            main()
    except Timeout:
        print(print_formatted("<red>Script is already running.</red>"))