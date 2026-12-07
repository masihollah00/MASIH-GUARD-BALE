"""Retired legacy arcade module.

Casino-themed simulations were removed from the public game catalog.
Use advanced_board_games.py for Ludo and Snakes & Ladders instead.
This compatibility module intentionally refuses old arcade launch requests.
"""

GAMES = []


def menu_text():
    return (
        "🎮 بخش آرکید قدیمی غیرفعال شده است.\n"
        "برای بازی‌های چندنفره از لودو یا مار و پله استفاده کنید."
    )


def keyboard():
    return []


def launch_game(bot, message, kind):
    return False


def handle_callback(bot, callback):
    return False
