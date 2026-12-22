"""Temporary player logs and per-user data locations."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


class PlayerFiles(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "Test User"
        self.folder = self.root / "ChatLogs"
        self.folder.mkdir(parents=True)
        self.log = self.folder / "Chat-26-01-05.log"
        self.log.write_bytes((
            "\ufeff26-01-05 10:00:00\t******** Logged In As Maple. Server Test. Timezone Offset +00:00:00.\r\n"
            '26-01-05 10:00:01\t[JSON:AddItem] {"FromEntityId":1,"FromName":"Spider",'
            '"Name":"Magic Sand","TypeId":3,"Stack":2}\r\n'
            "26-01-05 10:00:02\t******** Logged In As Clover. Server Test. Timezone Offset +00:00:00.\r\n"
        ).encode("utf-8"))
        env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "AppData/Local"),
                                      "XDG_CONFIG_HOME": str(self.root / ".config"),
                                      "XDG_DATA_HOME": str(self.root / "data")})
        env.start()
        self.addCleanup(env.stop)
