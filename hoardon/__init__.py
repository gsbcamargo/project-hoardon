"""Public identity shared by the app and the release builder."""
from datetime import date

APP_NAME = "Project Hoardon"
APP_ID = "project-hoardon"


def game_credit():
    return f"Some portions copyright {date.today().year} Elder Game, LLC."
