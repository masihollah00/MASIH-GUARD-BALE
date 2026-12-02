"""HTTP client for Bale Bot API, including multipart photo uploads."""
from pathlib import Path
import requests
from config import TOKEN, API_BASE


class BaleAPIError(RuntimeError):
    pass


class BaleClient:
    def __init__(self, token=None):
        self.token = token or TOKEN
        if not self.token:
            raise BaleAPIError("BALE_BOT_TOKEN تنظیم نشده است")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "MASIH-GUARD-BALE/1.1"})

    def call(self, method, **payload):
        response = self.session.post(
            API_BASE.format(token=self.token, method=method),
            json=payload,
            timeout=40,
        )
        response.raise_for_status()
        data = response.json()
        if not data.get("ok", data.get("success", False)):
            raise BaleAPIError(str(data.get("description") or data))
        return data.get("result", data.get("data"))

    def get_updates(self, offset=None, timeout=25):
        payload = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", **payload) or []

    def send_message(self, chat_id, text, **kwargs):
        return self.call("sendMessage", chat_id=chat_id, text=text, **kwargs)

    def send_photo(self, chat_id, photo, caption="", **kwargs):
        # Bale accepts a remote URL/file_id or a multipart uploaded image.
        if isinstance(photo, (str, Path)) and Path(str(photo)).is_file():
            url = API_BASE.format(token=self.token, method="sendPhoto")
            with open(photo, "rb") as image_file:
                data = {"chat_id": str(chat_id), "caption": caption}
                data.update({key: str(value) for key, value in kwargs.items() if value is not None})
                response = self.session.post(
                    url,
                    data=data,
                    files={"photo": (Path(photo).name, image_file, "image/jpeg")},
                    timeout=60,
                )
            response.raise_for_status()
            result = response.json()
            if not result.get("ok", result.get("success", False)):
                raise BaleAPIError(str(result.get("description") or result))
            return result.get("result", result.get("data"))
        return self.call("sendPhoto", chat_id=chat_id, photo=photo, caption=caption, **kwargs)

    def get_chat(self, chat_id):
        return self.call("getChat", chat_id=chat_id)

    def get_chat_member(self, chat_id, user_id):
        return self.call("getChatMember", chat_id=chat_id, user_id=user_id)

    def set_chat_permissions(self, chat_id, permissions):
        return self.call("setChatPermissions", chat_id=chat_id, permissions=permissions)

    def restrict_chat_member(self, chat_id, user_id, permissions, **kwargs):
        payload = {"chat_id": chat_id, "user_id": user_id, "permissions": permissions}
        payload.update(kwargs)
        try:
            return self.call("restrictChatMember", **payload)
        except Exception:
            # Compatibility fallback preserves the requested expiry timestamp.
            flat_payload = {"chat_id": chat_id, "user_id": user_id}
            flat_payload.update(permissions)
            flat_payload.update(kwargs)
            return self.call("restrictChatMember", **flat_payload)

    def ban_chat_member(self, chat_id, user_id, **kwargs):
        return self.call("banChatMember", chat_id=chat_id, user_id=user_id, **kwargs)

    def unban_chat_member(self, chat_id, user_id, **kwargs):
        return self.call("unbanChatMember", chat_id=chat_id, user_id=user_id, **kwargs)

    def create_chat_invite_link(self, chat_id, **kwargs):
        return self.call("createChatInviteLink", chat_id=chat_id, **kwargs)

    def export_chat_invite_link(self, chat_id):
        return self.call("exportChatInviteLink", chat_id=chat_id)

    def delete_message(self, chat_id, message_id):
        return self.call("deleteMessage", chat_id=chat_id, message_id=message_id)

    def answer_callback(self, callback_query_id, text="", **kwargs):
        return self.call("answerCallbackQuery", callback_query_id=callback_query_id, text=text, **kwargs)
