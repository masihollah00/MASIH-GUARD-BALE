"""Safe parsing helpers for MASIH GUARD Bale mini-app requests.

Mini-app data is user-controlled and is never treated as proof of identity,
group membership, admin status, or subscription status.
"""
import json

MINES_GAME_COMMANDS = {"mines": "میدان مین"}

BOARD_GAME_COMMANDS = {
    "ludo": "لودو",
    "snakes": "مار و پله",
}

CHESS_GAME_COMMANDS = {
    "chess": "شطرنج",
}

BATTLESHIP_GAME_COMMANDS = {
    "battleship": "نبرد دریایی",
}

MAFIA_GAME_COMMANDS = {
    "mafia": "/mafia",
}

BANG_GAME_COMMANDS = {
    "bang": "بنگ",
}

ADVANCED_GAME_COMMANDS = {
    "hokm": "حکم",
    "panto": "پانتومیم",
    "draw": "نقاشی گروهی",
    "family": "اسم و فامیل",
}


def parse_game_launch(raw):
    """Return (engine, command, game_id) for one allowlisted launch request."""
    if not isinstance(raw, str) or not raw or len(raw.encode("utf-8")) > 4096:
        raise ValueError("invalid mini-app payload size")
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        raise ValueError("invalid mini-app JSON") from None
    if not isinstance(payload, dict) or payload.get("action") != "launch_game":
        raise ValueError("unsupported mini-app action")
    game_id = payload.get("game")
    if not isinstance(game_id, str):
        raise ValueError("missing game identifier")
    if game_id in MINES_GAME_COMMANDS:
        return "mines", MINES_GAME_COMMANDS[game_id], game_id
    if game_id in CHESS_GAME_COMMANDS:
        return "chess", CHESS_GAME_COMMANDS[game_id], game_id
    if game_id in BATTLESHIP_GAME_COMMANDS:
        return "battleship", BATTLESHIP_GAME_COMMANDS[game_id], game_id
    if game_id in MAFIA_GAME_COMMANDS:
        return "mafia", MAFIA_GAME_COMMANDS[game_id], game_id
    if game_id in BANG_GAME_COMMANDS:
        return "bang", BANG_GAME_COMMANDS[game_id], game_id
    if game_id in BOARD_GAME_COMMANDS:
        return "board", BOARD_GAME_COMMANDS[game_id], game_id
    if game_id in ADVANCED_GAME_COMMANDS:
        return "advanced", ADVANCED_GAME_COMMANDS[game_id], game_id
    raise ValueError("game is not available")
