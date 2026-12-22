"""Calibrated loot-panel detection and asynchronous OCR for Windows and X11."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import queue
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import threading
from uuid import uuid4

import cv2
import numpy as np

from hoardon.storage import save_capture


def save_png(path, image):
    if not cv2.imwrite(str(path), image):
        raise OSError(f"Could not save {path}")


def load_image(path, mode=cv2.IMREAD_COLOR):
    image = cv2.imread(str(path), mode)
    if image is None:
        raise ValueError(f"Could not read image {path}")
    return image


def crop(image, rect):
    x, y, width, height = rect
    return image[y:y + height, x:x + width]


def calibrate(screenshot, output):
    image = load_image(screenshot)
    rects = []
    for label in ("1. Entire panel", "2. Upper left anchor", "3. Lower right anchor"):
        print(f"{label}. Drag a rectangle and press Enter.", flush=True)
        rect = tuple(int(value) for value in cv2.selectROI(label, image, showCrosshair=False))
        cv2.destroyWindow(label)
        if min(rect[2:]) < 8:
            raise ValueError("Select a rectangle that is at least 8×8 pixels.")
        rects.append(rect)
    panel, top, bottom = rects
    if (bottom[0] <= top[0] + top[2] or bottom[1] <= top[1] + top[3]
            or any(not (panel[0] <= box[0] and panel[1] <= box[1]
                        and box[0]+box[2] <= panel[0]+panel[2]
                        and box[1]+box[3] <= panel[1]+panel[3])
                   for box in (top, bottom))):
        raise ValueError("Choose opposite anchors fully inside the panel.")
    output.parent.mkdir(parents=True, exist_ok=True)
    calibration = {"left": top[0] - panel[0], "top": top[1] - panel[1],
                   "right": panel[0] + panel[2] - bottom[0],
                   "bottom": panel[1] + panel[3] - bottom[1],
                   "min_width": top[2] + bottom[2], "min_height": top[3] + bottom[3]}
    for key, box in (("upper", top), ("lower", bottom)):
        path = output.with_name(f"{output.stem}-{key}.png")
        save_png(path, crop(image, box))
        calibration[key] = path.name
    output.write_text(json.dumps(calibration, indent=2), encoding="utf-8")
    print(output)


class Detector:
    def __init__(self, path):
        self.config = json.loads(path.read_text(encoding="utf-8"))
        self.anchors = tuple(load_image(path.parent / self.config[key], cv2.IMREAD_GRAYSCALE)
                             for key in ("upper", "lower"))
        if any(anchor.std() < 5 for anchor in self.anchors):
            raise ValueError("Use anchors with visible texture, such as a distinctive edge and label.")
        self.last = None

    def locate(self, frame):
        height, width = frame.shape
        if self.last:
            x, y, w, h = self.last
            left, top = max(0, x-32), max(0, y-32)
            right, bottom = min(width, x+w+32), min(height, y+h+32)
            if self.match(frame[top:bottom, left:right], left, top, width, height):
                return self.last
        if self.match(frame, 0, 0, width, height):
            return self.last
        self.last = None
        return None

    def match(self, frame, left, top, width, height):
        points = []
        for anchor in self.anchors:
            if any(size < template for size, template in zip(frame.shape, anchor.shape)):
                return False
            response = cv2.matchTemplate(frame, anchor, cv2.TM_CCOEFF_NORMED)
            _, confidence, _, (x, y) = cv2.minMaxLoc(response)
            if confidence < 0.85:
                return False
            points.append((left+x, top+y))
        upper, lower = points
        x, y = upper[0]-self.config["left"], upper[1]-self.config["top"]
        right, bottom = lower[0]+self.config["right"], lower[1]+self.config["bottom"]
        if not (0 <= x < right <= width and 0 <= y < bottom <= height
                and right-x >= self.config["min_width"] and bottom-y >= self.config["min_height"]):
            return False
        self.last = x, y, right-x, bottom-y
        return True


def extract_text(image):
    enlarged = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    ok, encoded = cv2.imencode(".png", enlarged)
    if not ok:
        raise ValueError("Could not encode crop for OCR.")
    run = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "11"],
                         input=encoded.tobytes(), capture_output=True, timeout=8, check=True)
    return run.stdout.decode("utf-8", errors="replace").strip()


def inspect_frame(screenshot, calibration):
    frame = load_image(screenshot, cv2.IMREAD_GRAYSCALE)
    rect = Detector(calibration).locate(frame)
    if not rect:
        raise ValueError("Loot panel was not detected in this screenshot.")
    print(f"Detected loot panel {rect}")
    print(extract_text(crop(frame, rect)))


def window_geometry(window_id):
    found = subprocess.run(["xwininfo", "-id", window_id], text=True, capture_output=True,
                           timeout=2)
    if found.returncode or "IsViewable" not in found.stdout:
        return None
    match = re.search(r"Width:\s*(\d+)\s+Height:\s*(\d+)", found.stdout)
    if match:
        return tuple(map(int, match.groups()))
    return None


class LiveVision:
    def __init__(self, calibration, window_id, fps, db_path, session):
        if not 1 <= fps <= 60:
            raise ValueError("Choose --fps between 1 and 60.")
        if window_id and not re.fullmatch(r"(?:0x[0-9a-fA-F]+|[1-9]\d*)", window_id):
            raise ValueError("Use a numeric window ID.")
        commands = ["tesseract"]
        if sys.platform == "win32":
            from . import windows
            windows.user32.SetProcessDPIAware()
        else:
            if not window_id or not os.environ.get("DISPLAY"):
                raise ValueError("Linux live capture requires X11 and --window-id from xwininfo.")
            commands.extend(("xwininfo", "ffmpeg"))
        for command in commands:
            if not shutil.which(command):
                raise ValueError(f"{command} is required for live capture.")
        self.detector = Detector(calibration)
        self.window_id, self.fps = window_id, fps
        self.db_path, self.session = db_path, session
        self.directory = db_path.resolve().parent / "loot-captures"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.previous = None
        self.frames = queue.Queue(maxsize=32)
        self.stop = threading.Event()
        self.capture = threading.Thread(target=self.watch_window, daemon=True)
        self.ocr = threading.Thread(target=self.catalog, daemon=True)

    def __enter__(self):
        self.capture.start()
        self.ocr.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.capture.join(timeout=3)
        self.ocr.join(timeout=10)
        if self.ocr.is_alive():
            print("Some saved crops still need OCR. Find them in loot-captures/.", file=sys.stderr)

    def watch_window(self):
        while not self.stop.is_set():
            try:
                if sys.platform == "win32":
                    self.watch_windows_game()
                    continue
                geometry = window_geometry(self.window_id)
                if geometry:
                    self.read_window(*geometry)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"Capture: {error}", file=sys.stderr)
            self.stop.wait(1)

    def read_window(self, width, height):
        command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "x11grab",
                   "-window_id", self.window_id, "-framerate", str(self.fps), "-draw_mouse", "0",
                   "-video_size", f"{width}x{height}", "-i", os.environ["DISPLAY"],
                   "-threads", "1", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"]
        self.previous = None
        with subprocess.Popen(command, stdout=subprocess.PIPE, bufsize=0) as process:
            frame_size = width * height
            raw = bytearray()
            try:
                while not self.stop.is_set() and process.poll() is None:
                    if not select.select([process.stdout], [], [], 0.5)[0]:
                        continue
                    chunk = os.read(process.stdout.fileno(), frame_size - len(raw))
                    if not chunk:
                        break
                    raw.extend(chunk)
                    if len(raw) < frame_size:
                        continue
                    frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width)
                    raw = bytearray()
                    self.process_frame(frame)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()

    def watch_windows_game(self):
        from .windows import game_frame
        while not self.stop.is_set():
            image = game_frame(self.window_id)
            if image is None:
                self.previous = None
                self.stop.wait(1)
                continue
            self.process_frame(np.asarray(image.convert("L")))
            self.stop.wait(1 / self.fps)

    def process_frame(self, frame):
        rect = self.detector.locate(frame)
        if rect is None:
            self.previous = None
            return
        region = crop(frame, rect)
        thumb = cv2.resize(region, (180, 120), interpolation=cv2.INTER_AREA)
        if self.previous is not None:
            difference = cv2.absdiff(self.previous, thumb)
            if np.count_nonzero(difference > 22) < 20:
                return
        self.previous = thumb
        at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        path = self.directory / f"{uuid4().hex}.png"
        save_png(path, region)
        try:
            self.frames.put_nowait((at, path))
        except queue.Full:
            print(f"OCR queue full. Saved crop for review: {path}", file=sys.stderr)

    def catalog(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            while not self.stop.is_set() or self.capture.is_alive() or not self.frames.empty():
                try:
                    at, path = self.frames.get(timeout=0.3)
                except queue.Empty:
                    continue
                try:
                    text = extract_text(load_image(path, cv2.IMREAD_GRAYSCALE))
                except (ValueError, OSError, subprocess.SubprocessError) as error:
                    print(f"OCR failed for {path}: {error}", file=sys.stderr)
                    text = ""
                try:
                    save_capture(db, self.session, at, path, text)
                except sqlite3.Error as error:
                    print(f"Could not catalog {path}: {error}", file=sys.stderr)
