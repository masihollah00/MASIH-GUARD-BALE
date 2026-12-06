"""Safe parsing helpers for MASIH GUARD Bale mini-app requests.

Mini-app data is user-controlled and is never treated as proof of identity,
group membership, admin status, or subscription status.
"""
import json

MINES_GAME_COMMANDS = {"mines": "میدان مین"}

BASIC_GAME_COMMANDS = {
    "tic": "دوز",
    "number": "حدس عدد",
    "word": "حدس کلمه",
    "quiz": "مسابقه",
    "chain": "زنجیره کلمات",
    "dice": "تاس",
}
ARCADE_GAME_IDS = {
    "arc_blackjack", "arc_poker", "arc_roulette", "arc_baccarat", "arc_dice",
    "arc_craps", "arc_slots", "arc_wheel", "arc_mines", "arc_sports",
}

MAFIA_GAME_COMMANDS = {
    "mafia": "/mafia",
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
    if game_id in BASIC_GAME_COMMANDS:
        return "basic", BASIC_GAME_COMMANDS[game_id], game_id
    if game_id in MAFIA_GAME_COMMANDS:
        return "mafia", MAFIA_GAME_COMMANDS[game_id], game_id
    if game_id in ARCADE_GAME_IDS:
        return "arcade", game_id, game_id
    if game_id in ADVANCED_GAME_COMMANDS:
        return "advanced", ADVANCED_GAME_COMMANDS[game_id], game_id
    raise ValueError("game is not available")
